import { useId, type ReactNode } from "react";
import { Button } from "../../ui/Button";

/** A column beside or on the yellow note: its sign, then what it says. */
export function Part({
  sign,
  lang,
  end,
  note,
  children,
}: {
  sign: string;
  /** The language of the sign, when it is a name. */
  lang?: string;
  /** One text button beside the sign. */
  end?: ReactNode;
  note?: boolean;
  children: ReactNode;
}) {
  const id = useId();
  const heading = (
    <h2 className="ch-sign" id={id} lang={lang}>
      {sign}
    </h2>
  );
  const inside = (
    <>
      {end ? (
        <div className="ch-row">
          {heading}
          {end}
        </div>
      ) : (
        heading
      )}
      {children}
    </>
  );
  return (
    <section className={note ? "ch-note" : "stack"} aria-labelledby={id}>
      {note ? <div className="stack">{inside}</div> : inside}
    </section>
  );
}

/** A part of the page that could not be read. The rest stays. */
export function Failed({
  again,
  trying,
  alone,
  main,
}: {
  again: () => unknown;
  trying?: boolean;
  /** Whether everything else on the page is there. */
  alone?: boolean;
  main?: boolean;
}) {
  return (
    <div className="stack" role="alert">
      <strong>Could not load this part</strong>
      <p>{alone && "The rest of the page is up to date. "}Nothing is lost.</p>
      <div className="ch-acts">
        <Button main={main} busy={trying && "Trying again"} onClick={again}>
          Try again
        </Button>
      </div>
    </div>
  );
}

/** Another part that is missing for the reason the yellow note gives. */
export const NotRead = () => <p className="ch-soft">Not here yet.</p>;
