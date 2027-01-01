import {
  useCallback,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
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
  useLayoutEffect(() => {
    if (!ids.size || !last.current) return;
    const bar = document.querySelector<HTMLElement>(".held");
    if (!bar) return;
    const id = CSS.escape(last.current);
    const row = document.querySelector(
      `[data-job="${id}"], tr[data-id="${id}"]`,
    );
    const root = document.documentElement;
    const dock = document.querySelector<HTMLElement>(".ch-dock");
    let slip: HTMLElement | null = null;
    let room = 0;
    let previousSpace = 0;
    /** Keep the controls of the row in sight above all the bottom layers. */
    const reserve = () => {
      const barTop = bar.getBoundingClientRect().top;
      root.style.setProperty(
        "--picked-bar-edge",
        `${innerHeight - barTop + 8}px`,
      );
      const top = Math.min(
        barTop,
        slip?.getBoundingClientRect().top ?? innerHeight,
        dock?.getClientRects().length
          ? dock.getBoundingClientRect().top
          : innerHeight,
      );
      const space = innerHeight - top + 8;
      const shrank = space < previousSpace;
      previousSpace = space;
      root.style.setProperty("--picked-space", `${space}px`);
      // Keep the extra page length while picking so closing a slip cannot move the last row.
      room = Math.max(room, space);
      root.style.setProperty("--picked-height", `${room}px`);
      if (!row || shrank) return;
      const focus = document.activeElement;
      const controls = [...row.querySelectorAll(".tick, h2, th a")];
      if (focus && row.contains(focus)) controls.push(focus);
      const bounds = controls.map((control) => control.getBoundingClientRect());
      const bottom = Math.max(...bounds.map((rect) => rect.bottom));
      if (
        bounds.some((rect) => rect.top < innerHeight && rect.bottom > 0) &&
        bottom > top
      )
        window.scrollBy({ top: bottom - top + 8, behavior: "instant" });
    };
    const observer = new ResizeObserver(reserve);
    observer.observe(bar);
    if (dock) observer.observe(dock);
    /** The live regions stay in place as their popover is replaced or removed. */
    const followSlip = () => {
      if (slip) observer.unobserve(slip);
      slip = document.querySelector(".ch-slip.at:popover-open");
      if (slip) observer.observe(slip);
      reserve();
    };
    const messages = new MutationObserver(followSlip);
    for (const region of document.querySelectorAll("[data-slip-region]"))
      messages.observe(region, { childList: true });
    window.addEventListener("resize", reserve);
    followSlip();
    return () => {
      observer.disconnect();
      messages.disconnect();
      window.removeEventListener("resize", reserve);
      root.style.removeProperty("--picked-bar-edge");
      root.style.removeProperty("--picked-space");
      root.style.removeProperty("--picked-height");
    };
  }, [ids]);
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
