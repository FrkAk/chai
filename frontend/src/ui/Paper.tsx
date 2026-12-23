import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button, TextButton } from "./Button";

/** What happened, newest first. `when` and `what` are words, not numbers. */
export function Past({
  items,
}: {
  items: { id?: string; when: ReactNode; what: ReactNode; more?: ReactNode }[];
}) {
  return (
    <ol className="ch-past">
      {items.map(({ id, when, what, more }, index) => (
        <li key={id ?? index}>
          <span>{when}</span>
          <div>
            <strong>{what}</strong>
            {more && <br />}
            {more}
          </div>
        </li>
      ))}
    </ol>
  );
}

/** Copy to the clipboard, also where the page has no right to it. */
async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Without https the clipboard is refused: a hidden field and execCommand.
    const field = document.createElement("textarea");
    field.value = text;
    field.readOnly = true;
    field.style.position = "fixed";
    field.style.opacity = "0";
    // Inside an open sheet, or the sheet keeps the focus from the field.
    const active = document.activeElement as HTMLElement | null;
    (active?.closest("dialog") ?? document.body).append(field);
    field.select();
    const done = document.execCommand("copy");
    field.remove();
    active?.focus();
    return done;
  }
}

/** How long a copy button says what became of it. */
const SAID_MS = 2000;

/**
 * A button that copies a text and says so in its own words, or a `link` in the
 * middle of a line. What it copies stands in `children`, seen or `unseen`.
 */
export function CopyButton({
  text,
  link,
  children = "Copy",
}: {
  text: string;
  link?: boolean;
  children?: ReactNode;
}) {
  const [done, setDone] = useState<boolean | null>(null);
  const timer = useRef<number>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const Press = link ? TextButton : Button;
  return (
    <Press
      onClick={async () => {
        setDone(await copyText(text));
        clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setDone(null), SAID_MS);
      }}
    >
      <span aria-live="polite">
        {done === null ? children : done ? "Copied" : "Mark it and copy it"}
      </span>
    </Press>
  );
}

/** Something to copy: a command, an address, a key. */
export function Code({ children }: { children: string }) {
  return (
    <div className="ch-code">
      <code>{children}</code>
      <CopyButton text={children} />
    </div>
  );
}
