// A row under a finger: a swipe to the side does the two quick things, a long
// press picks the row. Up and down stays the scrolling of the page.
import { useRef, type PointerEvent } from "react";
import { LONG_PRESS_MS, PRESS_SLOP, swipeOutcome } from "../../ui/gestures";

interface Swipe {
  /** What a swipe to that side does, in the words that appear beside the row. */
  right: string;
  left: string;
  run: (side: "left" | "right") => void;
}

/**
 * The handlers of a row. The style sheet moves it by `--swiped` and shows the
 * words of `data-swipe`; `data-side` marks a swipe that is far enough.
 * Without `swipe` it only answers a long press.
 */
export function useTouch(swipe: Swipe | null, onLongPress: () => void) {
  const start = useRef<{ x: number; y: number; timer: number } | null>(null);
  // The click that ends a gesture opens nothing.
  const used = useRef(false);

  /** Let the row go back to its place. */
  const letGo = (row: HTMLElement) => {
    clearTimeout(start.current?.timer);
    start.current = null;
    row.style.removeProperty("--swiped");
    delete row.dataset.swipe;
  };
  const onUp = (event: PointerEvent<HTMLElement>) => {
    const row = event.currentTarget;
    const { side } = row.dataset;
    letGo(row);
    delete row.dataset.side;
    if (side) swipe?.run(side as "left" | "right");
  };
  return {
    onPointerDown: (event: PointerEvent<HTMLElement>) => {
      used.current = false;
      if (event.pointerType === "mouse" || !event.isPrimary) return;
      start.current = {
        x: event.clientX,
        y: event.clientY,
        timer: window.setTimeout(() => {
          used.current = true;
          start.current = null;
          onLongPress();
        }, LONG_PRESS_MS),
      };
    },
    onPointerMove: (event: PointerEvent<HTMLElement>) => {
      if (!start.current) return;
      const row = event.currentTarget;
      const dx = event.clientX - start.current.x;
      const dy = event.clientY - start.current.y;
      if (Math.hypot(dx, dy) < PRESS_SLOP) return;
      clearTimeout(start.current.timer);
      if (!swipe) return;
      used.current = true;
      row.style.setProperty("--swiped", `${dx}px`);
      row.dataset.swipe = dx > 0 ? swipe.right : swipe.left;
      row.dataset.to = dx > 0 ? "right" : "left";
      const side = swipeOutcome(dx, dy, row.offsetWidth);
      if (side) row.dataset.side = side;
      else delete row.dataset.side;
    },
    onPointerUp: onUp,
    onPointerCancel: (event: PointerEvent<HTMLElement>) => {
      delete event.currentTarget.dataset.side;
      letGo(event.currentTarget);
    },
    onClickCapture: (event: {
      preventDefault(): void;
      stopPropagation(): void;
    }) => {
      if (!used.current) return;
      used.current = false;
      event.preventDefault();
      event.stopPropagation();
    },
    /** A long press on a link would open the menu of the browser. */
    onContextMenu: (event: { preventDefault(): void }) => {
      if (start.current || used.current) event.preventDefault();
    },
  };
}
