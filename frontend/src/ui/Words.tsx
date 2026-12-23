import { useEffect, useId, useRef, useState } from "react";
import { LANGUAGES, languageCode, languageName } from "./languages";
import { Button } from "./Button";
import { Input } from "./Field";

/** One word as it was typed, without spaces around it, or null for none. */
const asTyped = (text: string) => text.trim() || null;

/**
 * Short words that belong together: skills, places, languages. Each can be
 * taken out, and one is added by typing it. A word still in the field when
 * the person goes on is added too, so nothing typed is lost. Put it into a
 * `Field` with `group`.
 */
export function Words({
  add,
  value,
  onChange,
  read = asTyped,
  show = (word) => word,
  known = [],
  unread,
  disabled,
}: {
  /** What the field asks for: "Add a skill". */
  add: string;
  value: string[];
  onChange: (words: string[]) => void;
  /** What is kept of a typed text, or null if it cannot be. */
  read?: (text: string) => string | null;
  /** The word on the screen for a kept one. */
  show?: (word: string) => string;
  /** Words the browser offers while typing. */
  known?: string[];
  /** Said when `read` gives null for a text. */
  unread?: string;
  disabled?: boolean;
}) {
  const id = useId();
  const list = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const [typed, setTyped] = useState("");
  const [wrong, setWrong] = useState(false);
  /** A word that is kept already, but still stands in the field. */
  const [late, setLate] = useState<string | null>(null);
  const shown = value.filter((word) => word !== late);

  // A tap that leaves the field is still going on: a new row of words would
  // move the button away from under it.
  useEffect(() => {
    if (late === null) return;
    const settle = () => {
      setLate(null);
      setTyped("");
    };
    let timer = setTimeout(settle, 600);
    const onClick = () => {
      clearTimeout(timer);
      timer = setTimeout(settle);
    };
    addEventListener("click", onClick, true);
    return () => {
      clearTimeout(timer);
      removeEventListener("click", onClick, true);
    };
  }, [late]);

  /** Take what is typed. A word that is there already is not added twice. */
  function take(leaving = false) {
    if (!typed.trim()) return;
    const word = read(typed);
    setWrong(word === null);
    if (word === null) return;
    const same = (one: string) => one.toLowerCase() === word.toLowerCase();
    const added = !value.some(same);
    if (added) onChange([...value, word]);
    if (added && leaving) return setLate(word);
    setLate(null);
    setTyped("");
  }

  /** Take a word out; the focus goes on to the next one or to the field. */
  function drop(index: number) {
    onChange(value.filter((_, at) => at !== index));
    const next = list.current?.querySelectorAll("button")[index + 1];
    (next ?? field.current)?.focus();
  }

  return (
    <>
      {shown.length > 0 && (
        <div className="ch-words" ref={list}>
          {shown.map((word, index) => (
            <span className="ch-word" key={word}>
              {show(word)}
              <button
                type="button"
                aria-label={`Remove ${show(word)}`}
                disabled={disabled}
                onClick={() => drop(index)}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
      <div className="ch-date">
        <Input
          ref={field}
          className="word"
          aria-label={add}
          placeholder={add}
          autoComplete="off"
          list={known.length ? `${id}-known` : undefined}
          disabled={disabled}
          value={typed}
          onChange={(event) => {
            setTyped(event.target.value);
            setWrong(false);
            setLate(null);
          }}
          onBlur={() => take(true)}
          onKeyDown={(event) => {
            if (event.key !== "Enter") return;
            // Enter adds the word and does not send the form around it.
            event.preventDefault();
            take();
          }}
          {...(wrong && {
            "aria-invalid": true,
            "aria-describedby": `${id}-wrong`,
          })}
        />
        {known.length > 0 && (
          <datalist id={`${id}-known`}>
            {known.map((word) => (
              <option key={word} value={word} />
            ))}
          </datalist>
        )}
        <Button disabled={disabled} onClick={() => take()}>
          Add
        </Button>
      </div>
      {wrong && (
        <span id={`${id}-wrong`}>
          <strong role="alert">{unread}</strong>
        </span>
      )}
    </>
  );
}

/** The languages someone speaks, kept as ISO 639-1 codes. */
export function Languages(props: {
  value: string[];
  onChange: (codes: string[]) => void;
  disabled?: boolean;
}) {
  return (
    <Words
      {...props}
      add="Add a language"
      read={languageCode}
      show={languageName}
      known={LANGUAGES.map(([, name]) => name)}
      unread="Chai does not know this language. Write its English name."
    />
  );
}
