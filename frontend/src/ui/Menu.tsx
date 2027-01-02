import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { onDevice } from "../api/client";
import { cx } from "./cx";
import { cycleIndex, typeahead } from "./keys";
import { Button, TextButton } from "./Button";

export interface MenuItem {
  /** What tells it apart where two may have the same words. */
  id?: string;
  label: string;
  /** What it does or why it cannot be chosen, on a line of its own. */
  hint?: string;
  /** Leaves chai: opens in a new tab. */
  href?: string;
  /** The one that is chosen now, in a menu that picks one of several. */
  on?: boolean;
  disabled?: boolean;
  /** Below a line, at the foot: what cannot be taken back. */
  last?: boolean;
  /** It works only at the computer, so a device does not offer it. */
  atComputer?: boolean;
  run?: () => void;
}

/** Put the menu below its button, or above it, and inside the window. */
function place(menu: HTMLElement, button: HTMLElement) {
  const { top, bottom, right } = button.getBoundingClientRect();
  const { width, height } = menu.getBoundingClientRect();
  const gap = 4;
  const edge = 16;
  const below = bottom + gap;
  const above = top - height - gap;
  const fits = below + height <= innerHeight - edge || above < edge;
  const lowest = Math.max(edge, innerHeight - height - edge);
  const farthest = document.documentElement.clientWidth - width - edge;
  menu.style.top = `${Math.min(fits ? below : above, lowest)}px`;
  menu.style.left = `${Math.max(edge, Math.min(right - width, farthest))}px`;
}

/** The items as drawn: buttons under each other, the last one set apart. */
function Items({
  items,
  onChoose,
}: {
  items: MenuItem[];
  onChoose: (item: MenuItem) => void;
}) {
  const offered = items.filter((item) => !(item.atComputer && onDevice));
  return offered.map((item) => {
    const shared = {
      role: item.on === undefined ? "menuitem" : "menuitemradio",
      "aria-checked": item.on,
      tabIndex: -1,
      className: cx(item.on && "on", item.last && "last") || undefined,
      onClick: () => onChoose(item),
    };
    const words = (
      <>
        {item.label}
        {item.hint && <small>{item.hint}</small>}
      </>
    );
    return item.href && !item.disabled ? (
      <a
        key={item.id ?? item.label}
        href={item.href}
        target="_blank"
        rel="noreferrer"
        {...shared}
      >
        {words}
      </a>
    ) : (
      <button
        key={item.id ?? item.label}
        type="button"
        aria-disabled={item.disabled || undefined}
        {...shared}
      >
        {words}
      </button>
    );
  });
}

/**
 * A button that opens a menu. Arrow keys, Home, End, the first letter and
 * Escape work, and the focus goes back to the button.
 */
export function Menu({
  children = "More",
  name,
  link,
  items,
}: {
  children?: ReactNode;
  /** Quiet, as a text button. */
  link?: boolean;
  /** The whole name for a screen reader, such as "More for Carbon Ledger". */
  name?: string;
  items: MenuItem[];
}) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  // Where the focus lands in the menu.
  const start = useRef<"first" | "last">("first");
  // A press on the button first lets the browser close the open menu.
  const wasOpen = useRef(false);

  /** The items that can be chosen, in order. */
  const choices = () => [
    ...(menu.current?.querySelectorAll<HTMLElement>(
      "[role^=menuitem]:not([aria-disabled])",
    ) ?? []),
  ];

  useLayoutEffect(() => {
    const box = menu.current;
    if (!open || !box || !button.current) return;
    box.showPopover();
    place(box, button.current);
    choices()
      .at(start.current === "first" ? 0 : -1)
      ?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    /** A menu no longer beside its button is worse than none. */
    const leave = (event: Event) => {
      if (event.target !== menu.current) setOpen(false);
    };
    addEventListener("resize", leave);
    addEventListener("scroll", leave, true);
    return () => {
      removeEventListener("resize", leave);
      removeEventListener("scroll", leave, true);
    };
  }, [open]);

  /** Open from the keyboard at the first or the last item. */
  function onButtonKey(event: KeyboardEvent) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    start.current = event.key === "ArrowDown" ? "first" : "last";
    setOpen(true);
  }

  /** Move among the items, or leave with Tab. */
  function onMenuKey(event: KeyboardEvent) {
    // The keys of the page behind stay out of an open menu.
    event.stopPropagation();
    const all = choices();
    const at = all.indexOf(document.activeElement as HTMLElement);
    if (event.key === "Tab") return close();
    let next = cycleIndex(event.key, at, all.length);
    if (next === null && /^\S$/.test(event.key))
      next = typeahead(
        all.map((item) => item.textContent),
        event.key,
        at,
      );
    if (next === null || next < 0) return;
    event.preventDefault();
    all[next]?.focus();
  }

  /** Close, with the focus back on the button. */
  function close() {
    button.current?.focus();
    setOpen(false);
  }

  const Trigger = link ? TextButton : Button;
  return (
    <>
      <Trigger
        ref={button}
        aria-label={name}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onPointerDown={() => (wasOpen.current = open)}
        onKeyDown={onButtonKey}
        onClick={() => {
          start.current = "first";
          setOpen(!open && !wasOpen.current);
          wasOpen.current = false;
        }}
      >
        {children}
      </Trigger>
      {open && (
        <div
          ref={menu}
          id={id}
          className="ch-menu"
          popover="auto"
          role="menu"
          aria-label={name ?? String(children)}
          onKeyDown={onMenuKey}
          onToggle={(event) => {
            // Escape or a press outside: the browser closed it.
            if (event.newState !== "closed") return;
            const active = document.activeElement;
            if (!active || active === document.body) button.current?.focus();
            setOpen(false);
          }}
        >
          <Items
            items={items}
            onChoose={(item) => {
              if (item.disabled) return;
              close();
              item.run?.();
            }}
          />
        </div>
      )}
    </>
  );
}

/** A menu that lies open in the page, for the page of parts. */
export function OpenMenu({ items }: { items: MenuItem[] }) {
  return (
    <div className="ch-menu" role="menu" aria-label="Menu of a row">
      <Items items={items} onChoose={() => undefined} />
    </div>
  );
}
