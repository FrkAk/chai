import { TextButton } from "../../ui/Button";
import { Trouble } from "../../ui/Trouble";
import { capital, named } from "../../ui/format";
import { Distances, Matches } from "./Distances";
import { cityDraft, type CityDraft } from "./city";
import ListedPlaces from "./ListedPlaces";
import { shortUrl, SITES } from "./model";
import { waits } from "./waiting";
import { fitWords, noInternet, readWords } from "./words";
import { useKindLabels, type useSourceTest } from "./queries";
import { nameOf, type Draft } from "./form";

/** How many of the found jobs a test shows. */
const SHOWN = 10;
/** Kinds whose name in chai says nothing about a job board behind them. */
const OWN = ["sites", "rss", "hnhiring", "arbeitnow"];

type Test = ReturnType<typeof useSourceTest>;

/** What the site said instead of jobs, in words that begin with its name. */
function answers(result: Test["result"], labels: Record<string, string>) {
  return (result?.diagnostics ?? []).flatMap((item) => {
    const provider = String(item.provider ?? "");
    const name = labels[provider] ?? capital(provider);
    const message = String(item.message ?? "").trim();
    if (!message) return [];
    if (noInternet(message))
      return ["Chai has no internet now. Test it again in a minute."];
    const until = typeof item.next_run_at === "string" && item.next_run_at;
    if (item.state === "deferred" && until) return [waits(until, name)];
    return [message.startsWith(name) ? message : `${name}: ${message}`];
  });
}

/** What a source finds, before it is saved. Nothing is kept of it. */
export default function Tested({
  test,
  draft,
  fresh,
  unread,
  word,
  onWord,
  onCities,
  onPlaces,
  onNarrow,
  onCompany,
}: {
  test: Test;
  draft: Draft;
  /** A new source, not a saved one or a copy. */
  fresh: boolean;
  /** The address could not be read, so there is nothing to save. */
  unread: boolean;
  /** Another place that is typed and not added yet. */
  word: string;
  onWord: (word: string) => void;
  onCities: (cities: CityDraft[]) => void;
  /** The person ticked other places. */
  onPlaces: (places: string[]) => void;
  /** Back to the words a title must have. */
  onNarrow: () => void;
  /** Offered when a search gave nothing: follow a company instead. */
  onCompany?: () => void;
}) {
  const labels = { ...useKindLabels(), ...Object.fromEntries(SITES) };
  const { phase, result, error, fetched, fetching, uncounted } = test;
  if (phase === "listing") return <p>This can take a minute.</p>;
  const cities =
    (draft.kind === "company" || draft.kind === "search") &&
    !Array.isArray(draft.places)
      ? (draft.places?.cities ??
        (unread || draft.kind === "search" ? null : [cityDraft()]))
      : null;
  const measured = !!result?.filters.circles?.length;
  const items =
    uncounted || measured ? [] : (result?.items ?? []).slice(0, SHOWN);
  const more = (result?.listed ?? result?.total ?? 0) > items.length;
  const places = result?.where ?? [];
  const grouped =
    !cities && (places.length > 1 || places.some(({ chosen }) => chosen));
  const kind = result?.kind;
  const address = result?.url && shortUrl(result.url);
  const same = address === shortUrl(draft.url.trim());
  const notes = answers(result, labels);
  const kept = Array.isArray(draft.places) ? draft.places : [];
  return (
    <>
      {result && !error && (
        <p>
          {draft.kind === "search"
            ? [`“${draft.query.trim()}”`, draft.location.trim()]
                .filter(Boolean)
                .join(", ")
            : nameOf(draft)}
          {kind &&
            !OWN.includes(kind) &&
            `, read through ${labels[kind] ?? capital(kind)}`}
          {address && !same && ` (${address})`}.
          {!measured &&
            !grouped &&
            more &&
            items.length > 1 &&
            ` These are the first ${items.length}.`}
        </p>
      )}
      {error &&
        (unread && (test.refused || test.silent) ? (
          <>
            <Trouble
              short={
                test.refused
                  ? "It does not let programs read this page."
                  : "Chai asked more than once."
              }
            >
              {test.silent && "Some employers do not answer programs, and "}
              Chai does not pretend to be a browser. Nothing is saved.
            </Trouble>
            <p>
              Open their list of jobs in your browser. It often has a different
              address than the front page. Paste that one, or add single jobs by
              hand.
            </p>
          </>
        ) : (
          <Trouble short={error}>
            {unread || (cities && draft.kind === "company")
              ? test.badAddress && !test.tooLarge
                ? "Nothing is saved. You can still add single jobs by hand."
                : "Nothing is saved."
              : "Nothing is lost. Go back to change something, or save it as it is and chai tries again later."}
          </Trouble>
        ))}
      {result?.automatic_collection === false && (
        <Trouble short="Chai cannot check this source by itself.">
          The site gives titles without the text of its ads.
        </Trouble>
      )}
      {notes.map((note) => (
        <p key={note}>{note}</p>
      ))}
      {draft.kind === "company" &&
        (cities ? (
          <>
            <Distances cities={cities} onChange={onCities} />
            {places.length > 1 && (
              <div>
                <TextButton onClick={() => onPlaces([])}>
                  Choose by name
                </TextButton>
              </div>
            )}
          </>
        ) : (
          (!unread || !fresh) && (
            <div>
              <TextButton onClick={() => onCities([cityDraft()])}>
                Choose by distance
              </TextButton>
            </div>
          )
        ))}
      {cities && measured && result && !uncounted && (
        <Matches
          jobs={result.place_matches}
          cities={cities}
          part={result.read != null ? readWords(result) : undefined}
        />
      )}
      {grouped && result && (
        <ListedPlaces
          places={places}
          ticked={kept}
          fresh={fresh}
          readOf={readWords(result)}
          uncounted={uncounted}
          word={word}
          onWord={onWord}
          onChange={onPlaces}
        />
      )}
      {!grouped && !unread && draft.kind === "company" && kept.length > 0 && (
        <p>
          From this company, chai keeps only ads in <bdi>{named(kept, 6)}</bdi>.
        </p>
      )}
      {grouped && items.length > 0 && (
        <p>
          {more
            ? `The first ${items.length === 1 ? "" : `${items.length} `}of them:`
            : items.length === 1
              ? "This is the job:"
              : "These are the jobs:"}
        </p>
      )}
      {items.length > 0 && (
        <div className="ch-rows" role="list">
          {items.map((item, index) => {
            const where = [
              draft.kind !== "company" && item.company,
              item.location || "No place given",
            ].filter(Boolean);
            return (
              <div key={index} role="listitem">
                <strong>{String(item.title || "No title")}</strong>
                <br />
                {where.join(", ").replaceAll(" · ", ", ")}
              </div>
            );
          })}
        </div>
      )}
      {phase === "details" && (
        <p>{`Chai reads their texts now, ${fetched} of ${fetching} so far.`}</p>
      )}
      {phase === "done" &&
        (items.length > 0 || (measured && result?.place_matches.length) ? (
          <p>
            Too many that do not fit?{" "}
            <TextButton onClick={onNarrow}>
              Only titles with certain words
            </TextButton>
          </p>
        ) : onCompany ? (
          <p>
            Job sites sometimes refuse to answer a program. Chai reads a
            company’s own careers page directly.{" "}
            <TextButton onClick={onCompany}>
              Follow one company instead
            </TextButton>
          </p>
        ) : (
          !error &&
          !uncounted && (
            <p>
              {result && fitWords(result)
                ? "You can still follow this company. Chai looks there again and keeps the ones that fit."
                : "You can still follow it. Chai looks there again."}
            </p>
          )
        ))}
    </>
  );
}
