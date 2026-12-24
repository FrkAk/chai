import { useState } from "react";
import { Button, TextButton } from "../../ui/Button";
import { Check, Field, Input } from "../../ui/Field";
import { formatNumber, named, plural } from "../../ui/format";
import { Trouble } from "../../ui/Trouble";
import { MOST_PLACES, PLACE_CHARS } from "./form";
import type { Place } from "./model";

/** How many places stand there before the others are asked for. */
const FIRST = 8;
/** How many places chai names at one company. */
const LISTED = 60;

/** Where the jobs of a company are, to tick the places the person could work in. */
export default function ListedPlaces({
  places,
  ticked,
  fresh,
  readOf,
  uncounted,
  word,
  onWord,
  onChange,
}: {
  places: Place[];
  /** The texts of those that are ticked. */
  ticked: string[];
  /** A new source: chai ticked the person's own places. */
  fresh: boolean;
  /** Only a part of the list was read: "the first 20 of 920 ads". */
  readOf?: string;
  /** The jobs in the ticked places could not be counted. */
  uncounted: boolean;
  /** Another place that is typed and not added yet. */
  word: string;
  onWord: (word: string) => void;
  onChange: (ticked: string[]) => void;
}) {
  // What was ticked when this opened comes first. No tick changes the order.
  const [first] = useState(() => {
    const begun = places.filter(({ text }) => ticked.includes(text));
    const others = places.filter((place) => !begun.includes(place));
    return [...begun, ...others]
      .slice(0, Math.max(FIRST, begun.length))
      .map(({ name }) => name);
  });
  // One that the person ticks later was not ticked by chai.
  const [yours] = useState(() =>
    places
      .filter((place) => place.yours && ticked.includes(place.text))
      .map(({ name }) => name),
  );
  const [all, setAll] = useState(false);
  const [adding, setAdding] = useState(!!readOf);
  const [typed, setTyped] = useState<string[]>([]);

  const added = typed.map(
    (text): Pick<Place, "name" | "text" | "jobs"> & Partial<Place> =>
      places.find((place) => place.text === text) ?? { name: text, text },
  );
  const shown = [
    ...first.flatMap(
      (name) => places.find((place) => place.name === name) ?? [],
    ),
    ...added.filter(({ name }) => !first.includes(name)),
  ];
  const rest = places
    .filter(({ name }) => !shown.some((place) => place.name === name))
    .sort((one, other) => one.name.localeCompare(other.name));
  const full = ticked.length >= MOST_PLACES;

  /** Tick the place that was typed, the one of the list if it is there. */
  function add() {
    const name = word.trim();
    if (!name || name.length > PLACE_CHARS || full) return;
    const same = places.find(
      (place) => place.name.toLowerCase() === name.toLowerCase(),
    );
    const text = same?.text ?? name;
    setTyped([...new Set([...typed, text])]);
    if (!ticked.includes(text)) onChange([...ticked, text]);
    onWord("");
  }
  /** `opened`: a press brought them, so the first one takes the focus. */
  const ticks = (of: typeof added, opened = false) => (
    <div className="where-ticks">
      {of.map(({ name, text, jobs, around }, index) => {
        const on = ticked.includes(text);
        return (
          <Check
            key={name}
            autoFocus={opened && index === 0}
            checked={on}
            disabled={full && !on}
            onChange={() =>
              onChange(
                on
                  ? ticked.filter((other) => other !== text)
                  : [...ticked, text],
              )
            }
          >
            <bdi>{name}</bdi>
            {around && " and towns around it"}{" "}
            {jobs !== undefined && (
              <span className="ch-soft">{formatNumber(jobs)}</span>
            )}
          </Check>
        );
      })}
    </div>
  );
  return (
    <div className="stack s" role="group" aria-labelledby="where-work">
      <strong id="where-work">Where could you work?</strong>
      <p>
        {fresh && yours.length > 0 && (
          <>
            Chai ticked <bdi>{named(yours)}</bdi>, because you look for work
            there.{" "}
          </>
        )}
        Nothing ticked means every place.
      </p>
      {ticks(shown)}
      {all && <div className="where-rest">{ticks(rest, true)}</div>}
      {all && places.length >= LISTED && (
        <p>
          These are the {LISTED} places with the most jobs. You can add another
          one.
        </p>
      )}
      {full && <p>A source can keep {MOST_PLACES} places.</p>}
      {readOf && (
        <p>
          Chai has read {readOf} for this list. Add a place that is missing.
        </p>
      )}
      {adding && (
        <form
          className="where-add"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            add();
          }}
        >
          <Field label="Another place">
            <Input
              autoComplete="off"
              autoFocus={!readOf}
              maxLength={PLACE_CHARS}
              value={word}
              onChange={({ target }) => onWord(target.value)}
            />
          </Field>
          <Button type="submit">Add</Button>
        </form>
      )}
      {((!all && rest.length > 0) || !adding) && (
        <div className="ch-acts">
          {!all && rest.length > 0 && (
            <TextButton onClick={() => setAll(true)}>
              Show {plural(rest.length, "more place", "more places")}
            </TextButton>
          )}
          {!adding && (
            <TextButton onClick={() => setAdding(true)}>
              Add another place
            </TextButton>
          )}
        </div>
      )}
      {uncounted && (
        <Trouble short="Chai could not count the jobs.">
          The ticks stay as they are.
        </Trouble>
      )}
    </div>
  );
}
