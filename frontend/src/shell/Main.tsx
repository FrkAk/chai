import { useEffect, useRef, type ReactNode } from "react";

/** A late line would move the page under someone already reading or working. */
export function pageInUse() {
  return !document.activeElement?.matches("body, #content") || scrollY > 0;
}

/** Another page was asked for and is not here yet: it takes the focus. */
let expected = false;

/**
 * The focus goes to the page, so that reading goes on there. While the code of
 * the next page loads there is none, and that page takes the focus itself.
 */
export function focusPage() {
  const page = document.getElementById("content");
  page?.focus({ preventScroll: true });
  expected = !page;
}

/** Waits for the button that was pressed last. */
let waiting: MutationObserver | undefined;

/**
 * Go on with `go` once `pressed` has left the page and the focus with it.
 * An answer can be here well before what it changes is drawn. Where the person
 * put the focus meanwhile, it stays. Only the last press counts.
 */
export function onceGone(pressed: Element | null, go: () => void) {
  waiting?.disconnect();
  const look = () => {
    if (pressed?.isConnected) return;
    changes.disconnect();
    if (document.activeElement === document.body) go();
  };
  const changes = (waiting = new MutationObserver(look));
  changes.observe(document.body, { childList: true, subtree: true });
  look();
}

/**
 * The page itself, below the header: a paper page without `className`, the
 * desk with `ch-main desk`. Every page has exactly one.
 */
export function Main({
  className = "ch-main",
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!expected) return;
    expected = false;
    main.current!.focus({ preventScroll: true });
  }, []);
  return (
    <main ref={main} id="content" tabIndex={-1} className={className}>
      {children}
    </main>
  );
}
