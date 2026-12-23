import {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import { cx } from "./cx";
import { formatNumber, plural } from "./format";
import { MONTHS, dayWords, readDay, today } from "./days";
import { TextButton } from "./Button";

/** What a control takes from the field around it. */
const Around = createContext<{ id?: string; "aria-describedby"?: string }>({});

/**
 * A name above a control, and below it what helps. With `error` the control
 * is marked, and `hint` says how to put it right.
 */
export function Field({
  label,
  hint,
  error,
  group,
  children,
}: {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  /** Several controls under one name: a day, a month, short words. */
  group?: boolean;
  children: ReactNode;
}) {
  const id = useId();
  const note = error || hint ? `${id}-note` : undefined;
  const control = {
    "aria-describedby": note,
    "aria-invalid": error ? true : undefined,
  };
  return (
    <div
      className="ch-field"
      {...(group && { role: "group", "aria-labelledby": `${id}-label` })}
    >
      {group ? (
        <span className="label" id={`${id}-label`}>
          {label}
        </span>
      ) : (
        <label htmlFor={id}>{label}</label>
      )}
      <Around value={group ? control : { id, ...control }}>{children}</Around>
      {note && (
        <span id={note}>
          {error && (
            <strong role="alert">
              {error}
              {hint && " "}
            </strong>
          )}
          {hint && <span className="ch-soft">{hint}</span>}
        </span>
      )}
    </div>
  );
}

/** Says by how much a text is too long. Its form is not sent before it fits. */
function TooLong({
  id,
  length,
  most,
}: {
  id: string;
  length: number;
  most: number;
}) {
  const said = useRef<HTMLElement>(null);
  useEffect(() => {
    const form = said.current!.closest("form");
    /** Go to the control, which stands before this. */
    function stop(event: Event) {
      event.preventDefault();
      event.stopPropagation();
      (said.current!.previousElementSibling as HTMLElement).focus();
    }
    form?.addEventListener("submit", stop);
    return () => form?.removeEventListener("submit", stop);
  }, []);
  return (
    <strong ref={said} id={id} role="alert">
      This is {plural(length - most, "character")} too long. It has{" "}
      {formatNumber(length)}, and {formatNumber(most)} fit.
    </strong>
  );
}

/**
 * What a control takes from around it, and what stands below it when it holds
 * more than `most` letters. The browser would cut the end off without a word.
 */
function useLimit(most: number | undefined, value: unknown) {
  const around = useContext(Around);
  const id = useId();
  const { length } = String(value ?? "");
  if (!most || length <= most) return { around };
  return {
    around: {
      ...around,
      "aria-invalid": true,
      "aria-describedby": cx(around["aria-describedby"], id),
    },
    tooLong: <TooLong id={id} length={length} most={most} />,
  };
}

/** One line to type in. `maxLength` is said and never cuts anything off. */
export function Input({
  className,
  maxLength,
  ...rest
}: ComponentProps<"input">) {
  const { around, tooLong } = useLimit(maxLength, rest.value);
  return (
    <>
      <input className={cx("ch-in", className)} {...around} {...rest} />
      {tooLong}
    </>
  );
}

/** Several lines to type in, with the same `maxLength`. */
export function Textarea({
  className,
  maxLength,
  ...rest
}: ComponentProps<"textarea">) {
  const { around, tooLong } = useLimit(maxLength, rest.value);
  return (
    <>
      <textarea className={cx("ch-in", className)} {...around} {...rest} />
      {tooLong}
    </>
  );
}

/** One of many, in the browser's own list. */
export function Select({ className, ...rest }: ComponentProps<"select">) {
  return (
    <select
      className={cx("ch-in", className)}
      {...useContext(Around)}
      {...rest}
    />
  );
}

/** One of the values of a filter, or any. */
export function OneOf({
  label,
  any = "Any",
  options,
  value,
  onChange,
}: {
  label: string;
  any?: string;
  options: Record<string, string>;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Field label={label}>
      <Select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">{any}</option>
        {Object.entries(options).map(([id, words]) => (
          <option key={id} value={id}>
            {words}
          </option>
        ))}
      </Select>
    </Field>
  );
}

/** A tick with its words. */
export function Check({
  children,
  ...rest
}: Omit<ComponentProps<"input">, "type">) {
  return (
    <label className="ch-check">
      <input type="checkbox" {...rest} />
      <span>{children}</span>
    </label>
  );
}

/**
 * A day in words, as "3 January 2027". `value` is the ISO day, or "" without
 * one. What cannot be read is given and shown as it was typed: `readDay` tells
 * the form that it cannot save it.
 */
export function Day({
  label,
  value,
  onChange,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (day: string) => void;
  disabled?: boolean;
}) {
  const id = useId();
  const around = useContext(Around);
  // The words while they are typed. After that the day is written out.
  const [typed, setTyped] = useState<string | null>(null);
  const wrong = readDay(typed ?? value) === null;
  return (
    <>
      <div className="ch-date">
        <Input
          className="day"
          aria-label={label}
          autoComplete="off"
          disabled={disabled}
          value={typed ?? (readDay(value) ? dayWords(value) : value)}
          onChange={({ target }) => {
            setTyped(target.value);
            onChange(readDay(target.value) ?? target.value);
          }}
          onBlur={() => setTyped(null)}
          onKeyDown={(event) => event.key === "Enter" && setTyped(null)}
          {...(wrong && {
            "aria-invalid": true,
            "aria-describedby": cx(id, around["aria-describedby"]),
          })}
        />
        <TextButton
          disabled={disabled}
          onClick={() => {
            setTyped(null);
            onChange(today());
          }}
        >
          Today
        </TextButton>
      </div>
      {wrong && (
        <span id={id}>
          <strong>Chai cannot read this day.</strong>{" "}
          <span className="ch-soft">Write it like {dayWords(today())}.</span>
        </span>
      )}
    </>
  );
}

/**
 * A month and a year. `value` is "2021-03", or "2021" when the month is not
 * known, or "". `onChange` gets what is chosen, also a year still being typed.
 */
export function Month({
  label,
  value,
  onChange,
  disabled,
  wrong,
  children,
}: {
  /** Names both controls: "Start" gives "Start month" and "Start year". */
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  /** Which of the two the error of the field around is about; both without it. */
  wrong?: "month" | "year";
  /** Beside them: "to now", or a tick "Until now". */
  children?: ReactNode;
}) {
  const [year, month = ""] = value.split("-");
  /** Only the control that is wrong is marked. */
  const mark = (part: "month" | "year") =>
    wrong && wrong !== part ? { "aria-invalid": undefined } : null;
  return (
    <div className="ch-date">
      <Select
        aria-label={`${label} month`}
        disabled={disabled}
        value={month}
        onChange={(event) =>
          onChange(year + (event.target.value && `-${event.target.value}`))
        }
        {...mark("month")}
      >
        {MONTHS.map((name, index) => (
          <option key={name} value={String(index + 1).padStart(2, "0")}>
            {name}
          </option>
        ))}
        {/* What is not asked for is not unknown either. */}
        <option value="">{disabled ? "Month" : "I do not know"}</option>
      </Select>
      <Input
        className="y"
        aria-label={`${label} year`}
        disabled={disabled}
        inputMode="numeric"
        value={year}
        onChange={(event) =>
          onChange(event.target.value.trim() + (month && `-${month}`))
        }
        {...mark("year")}
      />
      {children}
    </div>
  );
}

/** Choose files. The field stays out of sight; `open` shows the chooser. */
export function useChooser(
  take: (files: File[]) => void,
  {
    label,
    accept,
    several,
  }: { label?: string; accept?: string; several?: boolean } = {},
) {
  const input = useRef<HTMLInputElement>(null);
  return {
    open: () => input.current?.click(),
    field: (
      <input
        ref={input}
        type="file"
        hidden
        aria-label={label}
        accept={accept}
        multiple={several}
        onChange={(event) => {
          const files = [...(event.target.files ?? [])];
          // The same file can be chosen again, after it was put right too.
          event.target.value = "";
          if (files.length) take(files);
        }}
      />
    ),
  };
}
