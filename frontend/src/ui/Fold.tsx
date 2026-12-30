import { useState, type ReactNode } from "react";

/**
 * Something that lies folded until it is needed. Its content stays after the
 * first opening, so nothing typed in it is lost.
 */
export function Fold({
  title,
  open,
  keep,
  children,
}: {
  title: string;
  /** Whether it is open when it is first shown. */
  open?: boolean;
  /** Draw the content even before the first opening, for fields with drafts. */
  keep?: boolean;
  children: ReactNode;
}) {
  const [first] = useState(open);
  const [seen, setSeen] = useState(!!open);
  return (
    <details className="ch-fold" open={first} onToggle={() => setSeen(true)}>
      <summary className="fold">{title}</summary>
      <div className="stack">{(seen || keep) && children}</div>
    </details>
  );
}
