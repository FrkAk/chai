import { useEffect, useRef, type ReactNode } from "react";

/**
 * The fields of a form. Nothing goes into them while they are being saved: it
 * would be lost. After a refusal the person goes on in the same one.
 */
export function Fields({
  busy,
  children,
}: {
  busy: boolean;
  children: ReactNode;
}) {
  const at = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!busy && document.activeElement === document.body) at.current?.focus();
  }, [busy]);
  return (
    <div
      style={{ display: "contents" }}
      inert={busy}
      onFocus={(event) => {
        at.current = event.target;
      }}
    >
      {children}
    </div>
  );
}
