// The order of rows, changed by hand: drag a row by its grip, or press Alt
// with an arrow key in it.
import {
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type RefObject,
} from "react";
import { dropIndex, reordered } from "./gestures";

/** Put the grip into the row; the row is a direct child of the list. */
export function useOrder<Item>(
  list: RefObject<HTMLElement | null>,
  items: Item[],
  onMove: (from: number, to: number) => void,
) {
  const [drag, setDrag] = useState<{ from: number; to: number } | null>(null);
  const moved = useRef(onMove);
  moved.current = onMove;

  /** Follow the pointer until it is let go. */
  function start(index: number, event: PointerEvent<HTMLElement>) {
    if (event.button !== 0) return;
    event.preventDefault();
    const middles = [...list.current!.children].map((row) => {
      const { top, height } = row.getBoundingClientRect();
      return top + height / 2;
    });
    const grip = event.currentTarget;
    grip.setPointerCapture(event.pointerId);
    let to = index;
    setDrag({ from: index, to });
    /** Show the row where it would land. */
    const onPointer = (move: globalThis.PointerEvent) => {
      to = dropIndex(middles, index, move.clientY);
      setDrag({ from: index, to });
    };
    grip.addEventListener("pointermove", onPointer);
    grip.addEventListener(
      "lostpointercapture",
      () => {
        grip.removeEventListener("pointermove", onPointer);
        setDrag(null);
        if (to !== index) moved.current(index, to);
      },
      { once: true },
    );
  }

  return {
    /** The rows as they are shown now. */
    shown: drag ? reordered(items, drag.from, drag.to) : items,
    dragged: drag?.to,
    start,
    /** Alt and an arrow key move the row one place. */
    onKeyDown(index: number, event: KeyboardEvent) {
      const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (!event.altKey || !step) return;
      event.preventDefault();
      if (items[index + step]) onMove(index, index + step);
    },
  };
}
