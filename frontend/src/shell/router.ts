// The router: the current route from the location hash, and `navigate()`. Links
// are plain `<a href="#jobs">`; the hash change is read here. No address at all
// is Street.
import { useSyncExternalStore } from "react";
import { keepAgain, someUnkept } from "../ui/drafts";
import { HOME, resolve, href, type Route, type RouteId } from "./routes";

export { href, type Route, type RouteId };

const listeners = new Set<() => void>();
const hashNow = () => location.hash.replace(/^#/, "");
let last = typeof location === "undefined" ? "" : hashNow();
let cached: { hash: string; route: Route } | null = null;

function emit() {
  if (!hashNow()) history.replaceState(null, "", href(HOME));
  // Keep the way back through an editor and its children, including after Save.
  if (last.includes("from=review")) {
    const before = resolve(last);
    const next = resolve(hashNow());
    const editor = before.def.parent ?? before.id;
    if (
      (editor === "profile" || editor === "sources") &&
      editor === (next.def.parent ?? next.id) &&
      !next.query.has("from") &&
      before.query.get("from") === "review"
    ) {
      history.replaceState(
        null,
        "",
        location.hash + (next.query.size ? "&" : "?") + "from=review",
      );
    }
  }
  last = hashNow();
  for (const listener of listeners) listener();
}

/**
 * Going back from an open sheet whose draft this browser did not take: the
 * page stays, and the sheet is asked to close, which says why it does not.
 */
function isHeld() {
  const sheet = [...document.querySelectorAll("dialog[open]")].at(-1);
  if (!sheet) return false;
  // A word still being typed is taken when its field is left.
  const at = document.activeElement as HTMLElement | null;
  at?.blur();
  keepAgain();
  if (!someUnkept()) return false;
  at?.focus();
  history.pushState(null, "", "#" + last);
  sheet.dispatchEvent(new Event("cancel"));
  return true;
}

if (typeof window !== "undefined") {
  for (const name of ["hashchange", "popstate"])
    window.addEventListener(name, () => {
      if (hashNow() !== last && !isHeld()) emit();
    });
  emit();
}

function current(): Route {
  const hash = hashNow();
  if (cached?.hash !== hash) cached = { hash, route: resolve(hash) };
  return cached.route;
}

/** The route on screen; the component renders again when it changes. */
export function useRoute(): Route {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    current,
    current,
  );
}

/**
 * Go to an address ("#jobs?job=…", or href("application", { id })). With
 * `replace` the current history entry is replaced. Screens that read their
 * query from the address (useUrlState) are told with a popstate event.
 */
export function navigate(to: string, { replace = false } = {}) {
  const target = to.replace(/^#?/, "#");
  if (target.slice(1) !== last) {
    if (replace) history.replaceState(null, "", target);
    else history.pushState(null, "", target);
    emit();
  }
  window.dispatchEvent(new PopStateEvent("popstate"));
}
