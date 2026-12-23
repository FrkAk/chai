import { useState, type ReactNode } from "react";

/**
 * Something that lies folded until it is needed. It is drawn when it is first
 * opened and stays after that, so nothing typed in it is lost.
 */
export function Fold({
  title,
  open,
  children,
}: {
  title: string;
  /** Whether it is open when it is first shown. */
  open?: boolean;
  children: ReactNode;
}) {
  const [first] = useState(open);
  const [seen, setSeen] = useState(!!open);
  return (
    <details className="ch-fold" open={first} onToggle={() => setSeen(true)}>
      <summary className="fold">{title}</summary>
      <div className="stack">{seen && children}</div>
    </details>
  );
}
