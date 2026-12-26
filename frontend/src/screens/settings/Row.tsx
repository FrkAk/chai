import type { ReactNode } from "react";
import { cx } from "../../ui/cx";

/** One thing to see or to change: its name, a line about it, its control. */
export function Row({
  title,
  children,
  wrap,
  control,
}: {
  title?: ReactNode;
  children?: ReactNode;
  /** The control goes below the words where both have no room. */
  wrap?: boolean;
  control?: ReactNode;
}) {
  return (
    <div>
      <div className={cx("ch-row", wrap && "wrap")}>
        <div className="grow">
          {title && <strong>{title}</strong>}
          {title && children && <br />}
          {children}
        </div>
        {control}
      </div>
    </div>
  );
}
