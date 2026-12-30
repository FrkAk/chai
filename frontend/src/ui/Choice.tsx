import { useId, type ReactNode } from "react";

interface Option<T extends string> {
  value: T;
  label: ReactNode;
  hint?: ReactNode;
  disabled?: boolean;
}

/** One of several, each with room for what it means. */
export function Choice<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: Option<T>[];
  value: T | null;
  onChange: (value: T) => void;
}) {
  const name = useId();
  return (
    <div role="radiogroup" aria-label={label}>
      {options.map((option) => (
        <label className="ch-choice" key={option.value}>
          <input
            type="radio"
            name={name}
            checked={option.value === value}
            disabled={option.disabled}
            onChange={() => onChange(option.value)}
          />
          <span>
            <strong>{option.label}</strong>
            {option.hint && <br />}
            {option.hint}
          </span>
        </label>
      ))}
    </div>
  );
}

/** One of a few short words: a view, a filter, light or dark. */
export function PickOne<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: string }[];
  /** Nothing is pressed as long as nobody chose. */
  value: T | undefined;
  onChange: (value: T) => void;
}) {
  return (
    <div className="ch-pick" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={option.value === value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

/** On or off, at once. `labelledBy` is the id of the words beside it. */
export function Switch({
  labelledBy,
  on,
  onChange,
  disabled,
  busy,
}: {
  labelledBy: string;
  on: boolean;
  onChange: (on: boolean) => void;
  disabled?: boolean;
  busy?: boolean;
}) {
  return (
    <button
      type="button"
      className="ch-switch"
      role="switch"
      aria-checked={on}
      aria-labelledby={labelledBy}
      aria-busy={busy}
      aria-disabled={busy || undefined}
      disabled={disabled}
      onClick={busy ? undefined : () => onChange(!on)}
    >
      <span className={on ? "on" : undefined}>On</span>
      <span className={on ? undefined : "on"}>Off</span>
    </button>
  );
}
