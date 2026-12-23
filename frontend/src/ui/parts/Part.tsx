import type { ReactNode } from "react";

/** One part with its name. */
export function Part({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="stack">
      <h2 className="ch-sign">{title}</h2>
      {children}
    </section>
  );
}
