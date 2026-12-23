import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { cx } from "./cx";
import { CloseButton } from "./Button";

/** Where the focus was before each sheet opened. */
const openers = new WeakMap<Element, Element | null>();

/** Give the focus back, also past a sheet that made room for this one. */
function giveBack(sheet: Element) {
  let to = openers.get(sheet);
  while (to && !to.checkVisibility()) {
    const before = to.closest("dialog");
    to = before && openers.get(before);
  }
  (to as HTMLElement | null | undefined)?.focus();
}

/**
 * A sheet that asks, over the dimmed page. Render it only while it is open.
 * Escape and Close leave it, and so does a press beside it unless there is
 * something typed that would be lost. The focus starts at `data-focus` or at
 * Close, and goes back to where it was. Its buttons go into a `.foot`.
 */
export function Over({
  title,
  size,
  onClose,
  children,
}: {
  /** What this is, in the bar: "Delete for good". */
  title: string;
  /** 640 px without it; `wide` 960, `slim` 520, `side` at the right edge. */
  size?: "wide" | "slim" | "side";
  onClose: () => void;
  children: ReactNode;
}) {
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const pressed = useRef<EventTarget>(null);
  // Read before anything in it takes the focus by itself.
  const [opener] = useState(() => document.activeElement);

  useLayoutEffect(() => {
    const box = dialog.current!;
    openers.set(box, opener);
    box.showModal();
    box.querySelector<HTMLElement>("[data-focus]")?.focus();
    // Closing before React removes it lets the browser give the focus back.
    // It may remember a field of the sheet instead, which is gone then.
    return () => {
      box.close();
      const { activeElement } = document;
      if (activeElement === document.body || box.contains(activeElement))
        giveBack(box);
    };
  }, [opener]);

  // A direct child of .ch-app: life.css stops the pictures while it is there.
  return createPortal(
    <dialog
      ref={dialog}
      className="ch-over"
      aria-labelledby={id}
      onCancel={(event) => {
        // A file chooser inside has a cancel event of its own.
        if (event.target !== event.currentTarget) return;
        event.preventDefault();
        onClose();
      }}
      onClose={(event) => {
        // The browser may close it at a second Escape without asking.
        if (event.target === dialog.current && !dialog.current.open) onClose();
      }}
      onPointerDown={(event) => (pressed.current = event.target)}
      onClick={(event) => {
        const box = event.currentTarget;
        if (event.target !== box || pressed.current !== box) return;
        if (!box.querySelector("input, textarea, select")) onClose();
      }}
    >
      <section className={cx("ch-sheet", size)}>
        <div className="bar">
          <strong id={id}>{title}</strong>
          <CloseButton onClick={onClose} />
        </div>
        <div className="in">{children}</div>
      </section>
    </dialog>,
    document.querySelector(".ch-app")!,
  );
}
