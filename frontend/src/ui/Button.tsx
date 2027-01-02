import type { ComponentProps } from "react";
import { onDevice } from "../api/client";
import { cx } from "./cx";

type Props = ComponentProps<"button"> & {
  /** What is happening while it works, such as "Saving". It cannot be pressed. */
  busy?: string | false;
  /** It works only at the computer, so a device does not offer it. */
  atComputer?: boolean;
};

/** The shared behavior: pressed once, and still in its place while it works. */
function Pressable({
  busy,
  atComputer,
  onClick,
  type = "button",
  children,
  ...rest
}: Props) {
  if (atComputer && onDevice) return null;
  return (
    <button
      // A busy button stays focusable, and a second press sends nothing.
      type={busy ? "button" : type}
      aria-disabled={busy ? true : undefined}
      aria-busy={busy ? true : undefined}
      onClick={busy ? undefined : onClick}
      {...rest}
    >
      {busy ? (
        <span className="busy">
          <span aria-hidden="true">{children}</span>
          <span>{busy}</span>
        </span>
      ) : (
        children
      )}
    </button>
  );
}

/**
 * A button. Its words are a verb and name the result; `main` is the one that
 * matters most, once per sheet. A link that looks like a button is
 * `<a className="ch-btn">`.
 */
export function Button({
  main,
  className,
  ...rest
}: Props & { main?: boolean }) {
  return (
    <Pressable className={cx("ch-btn", main && "main", className)} {...rest} />
  );
}

/** The cross at the right edge of a window, a slip or a panel: it closes. */
export function CloseButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      className="ch-close"
      aria-label="Close"
      onClick={onClick}
    >
      ×
    </button>
  );
}

/** A text button: go somewhere, undo, close, or the quieter choice. */
export function TextButton({ className, ...rest }: Props) {
  return <Pressable className={cx("ch-link", className)} {...rest} />;
}
