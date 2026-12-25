// Where the focus stays while the rows of a list change under it.
import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import { focusPage } from "../../shell/Main";

/** The link of a row, which stands for the row on the keyboard. */
const LINK = "th a";

/**
 * Keep the focus in the list. A row that moves takes its link out of the page
 * for a moment, and with it the focus: it comes back to the same row. After
 * `act` on a row that then stands elsewhere or is gone, the row now in its
 * place has it, so that a long list can be worked off with one key.
 */
export function useRowFocus(
  list: RefObject<HTMLElement | null>,
  order: readonly string[],
) {
  /** The row with the focus, or the one that had it. */
  const at = useRef<string | null>(null);
  const acted = useRef<{ id: string; index: number; over: boolean }>(null);

  /** Put the focus on a row, in sight. */
  const focus = (index: number) =>
    list.current?.querySelectorAll<HTMLElement>(LINK)[index]?.focus();

  useEffect(() => {
    /** Remember the row, or that the focus is somewhere else now. */
    const onFocus = ({ target }: Event) => {
      const element = target as HTMLElement;
      if (element.closest("dialog")) return;
      at.current =
        element.closest<HTMLElement>("tr[data-id]")?.dataset.id ?? null;
      if (at.current !== acted.current?.id) acted.current = null;
    };
    /** A press beside the rows leaves the list. On a row the focus follows. */
    const onPress = () => (at.current = null);
    document.addEventListener("focusin", onFocus);
    document.addEventListener("pointerdown", onPress);
    return () => {
      document.removeEventListener("focusin", onFocus);
      document.removeEventListener("pointerdown", onPress);
    };
  }, []);

  useLayoutEffect(() => {
    if (at.current === null || document.querySelector("dialog[open]")) return;
    const lost = document.activeElement === document.body;
    if (acted.current?.id === at.current) {
      const { id, index, over } = acted.current;
      if (order[index] === id && !over) return;
      acted.current = null;
      if (order[index] !== id) {
        if (order.length) return focus(Math.min(index, order.length - 1));
        at.current = null;
        return focusPage();
      }
    }
    if (lost) focus(order.indexOf(at.current));
  });

  return {
    focus,
    /** The place of the focused row, or -1. */
    index: () => (at.current === null ? -1 : order.indexOf(at.current)),
    /** Change a row with `run`, and keep its place in mind until it is over. */
    act: async <T>(id: string, run: () => Promise<T>) => {
      const mine = { id, index: order.indexOf(id), over: false };
      acted.current = mine;
      try {
        return await run();
      } finally {
        mine.over = true;
      }
    },
  };
}
