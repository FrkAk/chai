import { useEffect, useState, type MouseEvent, type ReactNode } from "react";
import { Button } from "./Button";
import { isRefusal } from "../api/refusal";
import { useOffline } from "./Frame";

/**
 * Something did not work: what happened, then how to go on, beside its cause.
 * `title` is for a part or a `page` that could not be read, with Try again.
 * `short` is one bold sentence for something smaller, such as a file.
 */
export function Trouble({
  title,
  short,
  page,
  children,
  onRetry,
  trying,
}: {
  title?: string;
  short?: string;
  /** It stands for the whole page and has more room. */
  page?: boolean;
  children?: ReactNode;
  onRetry?: (event: MouseEvent) => void;
  /** Whether it is being tried again now. */
  trying?: boolean;
}) {
  if (short)
    return (
      <div className="ch-trouble" role="alert">
        <strong>{short}</strong> {children}
      </div>
    );
  const again = onRetry && (
    <Button main busy={trying && "Trying again"} onClick={onRetry}>
      Try again
    </Button>
  );
  if (page)
    return (
      <div className="ch-trouble" role="alert">
        <div className="stack">
          <div className="ch-lead">{title}</div>
          <p>{children}</p>
          {again && <div className="ch-acts">{again}</div>}
        </div>
      </div>
    );
  return (
    <div className="ch-trouble" role="alert">
      <div className="ch-lead">{title}</div>
      <p>{children}</p>
      {again}
    </div>
  );
}

/**
 * A press did not work. Only a refusal says that nothing was done; without an
 * answer nobody knows, and `unsure` says how to go on then.
 */
export function NotDone({
  error,
  what,
  unsure,
  children,
}: {
  error: unknown;
  /** What is sure after a refusal: "It is not deleted." */
  what: string;
  unsure: ReactNode;
  /** Why it was refused. */
  children?: ReactNode;
}) {
  return isRefusal(error) ? (
    <Trouble short={what}>{children}</Trouble>
  ) : (
    <Trouble short="Chai did not answer.">{unsure}</Trouble>
  );
}

/** A page that cannot be shown: why, and the one way on. */
export function LostPage({
  title,
  children,
  action,
}: {
  title: string;
  children: ReactNode;
  /** The way on: a `Button` or an `<a className="ch-btn main">`. */
  action: ReactNode;
}) {
  return (
    <div className="stack ch-lost">
      <h1 className="ch-sign">{title}</h1>
      <p>{children}</p>
      <div className="ch-acts">{action}</div>
    </div>
  );
}

/** How long a page may take before it says so. */
const PATIENCE_MS = 400;

/**
 * What is being read or opened, in a sentence, once it takes a moment. A read
 * that begins offline waits for the network, so nothing is being read then.
 */
export function Waiting({ children }: { children: string }) {
  const [late, setLate] = useState(false);
  const offline = useOffline();
  useEffect(() => {
    const timer = setTimeout(() => setLate(true), PATIENCE_MS);
    return () => clearTimeout(timer);
  }, []);
  return (
    <p className="ch-lead" role="status" data-waiting="">
      {late && (offline ? "This comes when you are back online." : children)}
    </p>
  );
}
