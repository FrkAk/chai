import {
  useEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import { TextButton } from "./Button";
import { Field, Input } from "./Field";

/**
 * A field for a password, with a button that shows it. It is hidden at first
 * and again when its form is sent, so that nobody reads it from the screen
 * afterwards.
 */
export function Password({
  label,
  hint,
  error,
  ...rest
}: Omit<ComponentProps<"input">, "type"> & {
  label: string;
  hint?: ReactNode;
  error?: ReactNode;
}) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const { form } = input.current!;
    const hide = () => setShown(false);
    form?.addEventListener("submit", hide);
    return () => form?.removeEventListener("submit", hide);
  }, []);
  return (
    <Field label={<span id={id}>{label}</span>} hint={hint} error={error}>
      <div className="ch-secret">
        <Input
          ref={input}
          type={shown ? "text" : "password"}
          // What is shown is still a secret: no browser may check or change it.
          spellCheck={false}
          autoCapitalize="none"
          autoCorrect="off"
          {...rest}
        />
        <TextButton
          aria-label={shown ? "Hide password" : "Show password"}
          aria-describedby={id}
          // The field keeps the focus, and a phone its keyboard.
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => setShown(!shown)}
        >
          {shown ? "Hide" : "Show"}
        </TextButton>
      </div>
    </Field>
  );
}
