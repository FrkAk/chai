import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import { selectRange, toggleSelected } from "./gestures";
import { TextButton } from "./Button";

/** The rows picked to do one thing with several of them. */
export interface Picked {
  ids: ReadonlySet<string>;
  /** Pick a row, or take it out. */
  toggle: (id: string) => void;
  /** With Shift: every row from the last one to this one, in `order`. */
  extend: (order: readonly string[], id: string) => void;
  clear: () => void;
}

/** What is picked in one list. */
export function usePicked(): Picked {
  const [ids, setIds] = useState<ReadonlySet<string>>(() => new Set());
  const last = useRef<string | null>(null);
  const toggle = useCallback((id: string) => {
    last.current = id;
    setIds((now) => toggleSelected(now, id));
  }, []);
  const extend = useCallback((order: readonly string[], id: string) => {
    const from = last.current;
    last.current = id;
    setIds((now) => selectRange(now, order, from, id));
  }, []);
  const clear = useCallback(() => {
    last.current = null;
    setIds(new Set());
  }, []);
  return useMemo(
    () => ({ ids, toggle, extend, clear }),
    [ids, toggle, extend, clear],
  );
}

/** The tick of a row. A press with Shift picks all rows from the last one. */
export function Tick({
  id,
  name,
  order,
  picked,
  children,
}: {
  id: string;
  /** What the row is, for a screen reader: "Voltline Grid Analytics". */
  name: string;
  /** All rows as they are shown. */
  order: readonly string[];
  picked: Picked;
  /** Words beside it: "Pick". */
  children?: ReactNode;
}) {
  return (
    <label className="ch-check tick">
      <input
        type="checkbox"
        aria-label={`Pick ${name}`}
        checked={picked.ids.has(id)}
        onChange={(event) =>
          (event.nativeEvent as MouseEvent).shiftKey
            ? picked.extend(order, id)
            : picked.toggle(id)
        }
      />
      {children && <span>{children}</span>}
    </label>
  );
}

/** How many are picked and what to do with them. Gone when none is. */
export function PickedBar({
  picked,
  children,
}: {
  picked: Pick<Picked, "clear"> & { ids: { size: number } };
  children: ReactNode;
}) {
  if (!picked.ids.size) return null;
  return (
    <div className="ch-bar" role="group" aria-label="With what is picked">
      <strong>{picked.ids.size} picked</strong>
      {children}
      <TextButton onClick={picked.clear}>Clear</TextButton>
    </div>
  );
}
