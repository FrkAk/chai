// The country a person lives in, asked in the first steps and in What I look for.
import { useRef } from "react";
import { useMatching } from "../../query/shell";
import { TextButton } from "../../ui/Button";
import { countries, countryIn, countryName } from "../../ui/countries";
import { Field, Select } from "../../ui/Field";
import { PROGRAMS } from "../ai/programNames";

const ALL = countries();

export function Country({
  value,
  from,
  onChange,
  disabled,
}: {
  /** Its code, or "" as long as nobody said it. */
  value: string;
  /** Texts that can name it. It is offered, and counts only once it is pressed. */
  from: string[];
  onChange: (code: string) => void;
  disabled?: boolean;
}) {
  const box = useRef<HTMLDivElement>(null);
  const reader = useMatching(({ background, harness }) =>
    background && harness ? PROGRAMS[harness].name : "",
  ).data;
  const offered = value ? "" : countryIn(from);
  return (
    <div className="stack s" ref={box}>
      <Field
        label="Country you live in"
        hint="Some remote jobs are only for people in certain countries."
      >
        <Select
          value={value}
          disabled={disabled}
          onChange={({ target }) => onChange(target.value)}
        >
          <option value="">Not said</option>
          {ALL.map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
        </Select>
      </Field>
      {offered && (
        <p>
          Do you live in <strong>{countryName(offered)}</strong>?{" "}
          <TextButton
            disabled={disabled}
            onClick={() => {
              onChange(offered);
              box.current?.querySelector("select")?.focus();
            }}
          >
            Yes, {countryName(offered)}
          </TextButton>
        </p>
      )}
      {reader && (
        <p className="ch-soft">It goes to {reader} with your background.</p>
      )}
    </div>
  );
}
