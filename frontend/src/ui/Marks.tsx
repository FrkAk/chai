import type { ReactNode } from "react";

/** The words of a verdict. Its reason always follows. */
const VERDICTS = { fits: "Fits", maybe: "Maybe", no: "Doesn’t fit" };

/** Whether a job fits: a word with its own shape, then the reason. */
export function Verdict({
  is,
  children,
}: {
  is: keyof typeof VERDICTS;
  children: ReactNode;
}) {
  return (
    <span className={`ch-verdict ${is}`}>
      <b>{VERDICTS[is]}</b>
      {children}
    </span>
  );
}

/** The words of a sent application. */
const STATUSES = {
  applied: "Applied",
  interview: "Interview",
  offer: "Offer",
  closed: "Closed",
};

/** The status of a sent application, like a small stamp. */
export function Mark({ is }: { is: keyof typeof STATUSES }) {
  return <span className={`ch-mark ${is}`}>{STATUSES[is]}</span>;
}

/** The lamp over the door: this application is ready to send. */
export function Lamp({ children = "Ready to send" }: { children?: string }) {
  return <span className="ch-lamp">{children}</span>;
}

/**
 * The state of a fact: checked (`ok`), ask first (`ask`), hidden (`hid`), or
 * without `is` still open. The words are the caller's.
 */
export function Fact({
  is,
  children,
}: {
  is?: "ok" | "ask" | "hid";
  children: ReactNode;
}) {
  return <span className={`ch-fact ${is ?? ""}`}>{children}</span>;
}

/** A place in a paper to look at, with what to look for above it. */
export function Look({
  what,
  children,
}: {
  what: ReactNode;
  children: ReactNode;
}) {
  return (
    <span className="ch-look">
      <small>{what}</small>
      {children}
    </span>
  );
}

/**
 * A space without width between a word and its count. They stand apart by
 * their margins; a screen reader reads them as one word without it.
 */
export function Gap() {
  return <span className="gap"> </span>;
}
