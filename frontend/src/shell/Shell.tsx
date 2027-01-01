import {
  Suspense,
  lazy,
  startTransition,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useWaiting } from "../query/shell";
import { Dock, Header, type Place } from "../ui/Frame";
import { isModKey, isTyping, plainKey } from "../ui/keys";
import { Slips } from "../ui/Slip";
import { ShellContext, type ShellApi } from "./context";
import { Lines } from "./Lines";
import { UpdateLine } from "./UpdateLine";
import { focusPage } from "./Main";
import { href, navigate, useRoute } from "./router";
import { match, ROUTES } from "./routes";
import { Screen, preload } from "./Screens";
import { CHORD_MS, readKey, type ShellAction } from "./shortcuts";

// These load when they are first opened; the first page stays small.
const Search = lazy(() => import("./Search"));
const AddJob = lazy(() => import("./AddJob"));
const Keys = lazy(() => import("./Keys"));
// It is not worth a broken frame: without its code the header goes without it.
const AiNow = lazy(() =>
  import("./AiNow").catch(() => ({ default: () => null })),
);

/** The sheet of the frame that is open. */
type Sheet = "search" | "first" | "add" | "keys" | null;

/** An inert PDF preview can focus its own dialog while the person types. */
function keepTyping({ target, relatedTarget }: FocusEvent) {
  if (relatedTarget || !(target instanceof HTMLElement) || !isTyping(target))
    return;
  // Chrome finishes routing keys to the viewer after blur and its microtasks.
  // Only take them back from a preview, never from a control the person chose.
  setTimeout(() => {
    if (
      document.hasFocus() &&
      document.activeElement?.matches("object[inert], iframe[inert]")
    )
      target.focus({ preventScroll: true });
  });
}

/** Says how high the header is with its lines: what stays in sight stands below. */
function measure(head: HTMLDivElement) {
  const size = new ResizeObserver(() =>
    document.documentElement.style.setProperty(
      "--head",
      `${head.getBoundingClientRect().height}px`,
    ),
  );
  size.observe(head);
  return () => size.disconnect();
}

/** Loads the code of a page when the pointer reaches a link to it. */
function onPointerOver({ target }: PointerEvent) {
  const link = (target as Element).closest?.('a[href^="#"]');
  const route = link && match(link.getAttribute("href")!);
  if (route) preload(route.id);
}

/**
 * The frame around every page: the header, the line under it, the page, the
 * dock on a phone, the sheets that open anywhere, and the keys that work
 * everywhere.
 */
export function Shell({
  onSignOut,
  demo = false,
}: {
  onSignOut: () => void;
  /** A demo: every page says so. */
  demo?: boolean;
}) {
  const route = useRoute();
  const waiting = useWaiting();
  const [sheet, setSheet] = useState<Sheet>(null);
  // Without a transition React shows the empty fallback first, and then holds
  // the loaded sheet back for a third of a second.
  const openSheet = useCallback(
    (next: Parameters<typeof setSheet>[0]) =>
      startTransition(() => setSheet(next)),
    [],
  );
  const [name, setTitle] = useState<string | null>(null);

  const title = name ?? route.def.title;
  const shell = useMemo<ShellApi>(
    () => ({
      demo,
      addJob: () => openSheet("add"),
      addFirstJob: () => openSheet("first"),
      search: () => openSheet("search"),
      signOut: onSignOut,
      title,
      setTitle,
    }),
    [demo, onSignOut, openSheet, title],
  );
  useEffect(() => {
    document.title = `${title} · Chai`;
  }, [title]);

  // Another page starts at the top, and reading goes on in it.
  const pageKey = `${route.id}:${route.params.id ?? ""}`;
  const previous = useRef(pageKey);
  useEffect(() => {
    if (previous.current === pageKey) return;
    previous.current = pageKey;
    window.scrollTo(0, 0);
    document.getElementById("content")?.scrollTo(0, 0);
    focusPage();
  }, [pageKey]);

  useEffect(() => {
    document.addEventListener("pointerover", onPointerOver);
    document.addEventListener("focusout", keepTyping);
    return () => {
      document.removeEventListener("pointerover", onPointerOver);
      document.removeEventListener("focusout", keepTyping);
    };
  }, []);

  // The keys that work everywhere. A page's own keys come first
  // (defaultPrevented); nothing happens while a sheet is open or in a field,
  // except the search.
  const pending = useRef<{ key: string; at: number } | null>(null);
  useEffect(() => {
    /** Do what a key asks for. */
    const run = (action: ShellAction) => {
      if (action.kind === "go") navigate(href(action.route));
      else if (action.kind === "add-job") openSheet("add");
      else if (action.kind === "search") openSheet("search");
      else openSheet("keys");
    };
    const onKey = (event: KeyboardEvent) => {
      const busy = document.querySelector("dialog[open]");
      if (event.key.toLowerCase() === "k" && isModKey(event)) {
        event.preventDefault();
        openSheet((open) =>
          open === "search" ? null : busy ? open : "search",
        );
        return;
      }
      if (event.defaultPrevented || busy) return;
      const key = plainKey(event);
      if (!key) return;
      const chord =
        pending.current && Date.now() - pending.current.at < CHORD_MS
          ? pending.current.key
          : null;
      const next = readKey(key, chord);
      pending.current = next.pending
        ? { key: next.pending, at: Date.now() }
        : null;
      if (!next.action) return;
      event.preventDefault();
      run(next.action);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [openSheet]);

  const close = useCallback(() => setSheet(null), []);
  const places: Place[] = [
    { id: "street", label: ROUTES.street.title, href: href("street") },
    {
      id: "desk",
      label: ROUTES.desk.title,
      href: href("desk"),
      count: waiting.desk,
    },
    {
      id: "jobs",
      label: ROUTES.jobs.title,
      href: href("jobs"),
      count: waiting.jobs,
    },
    { id: "cv", label: ROUTES.profile.title, href: href("profile") },
  ];
  const here = route.def.place;
  return (
    <ShellContext value={shell}>
      <Slips>
        <a
          className="skip"
          href="#content"
          onClick={(event) => {
            // The hash is the address: move the focus without changing it.
            event.preventDefault();
            focusPage();
          }}
        >
          Skip to content
        </a>
        <div ref={measure} className="ch-head">
          <Header
            demo={demo}
            places={[
              ...places,
              {
                id: "more",
                label: ROUTES.settings.title,
                href: href("settings"),
              },
            ]}
            here={here}
            ai={
              <Suspense fallback={null}>
                <AiNow />
              </Suspense>
            }
            onSearch={shell.search}
            onAdd={shell.addJob}
          />
          <Lines demo={demo} />
          {!demo && (
            <UpdateLine
              street={route.id === "street"}
              applications={waiting.applications}
            />
          )}
        </div>
        <Screen id={route.id} pageKey={pageKey} />
        <Dock
          places={[
            ...places,
            {
              id: "more",
              label: ROUTES.more.title,
              href: href("more"),
              count: waiting.more,
              waits: waiting.more ? "The AI needs you" : undefined,
            },
          ]}
          here={here}
        />
        <Suspense fallback={null}>
          {sheet === "search" && (
            <Search
              onClose={close}
              onAdd={shell.addJob}
              onKeys={() => openSheet("keys")}
              onSignOut={onSignOut}
            />
          )}
          {(sheet === "add" || sheet === "first") && (
            <AddJob setup={sheet === "first"} onClose={close} />
          )}
          {sheet === "keys" && <Keys onClose={close} />}
        </Suspense>
      </Slips>
    </ShellContext>
  );
}
