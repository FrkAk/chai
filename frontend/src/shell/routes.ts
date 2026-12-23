// The table of addresses: every page's hash route, merged from one file per
// area (areas/). Pure (no React), so the matching is tested directly.
//
//   #jobs?job=…          a page, with its state in the query
//   #applications/AP-1   a page one level down, with a path parameter
import type { RouteDef } from "./area.ts";
import { desk } from "./areas/desk.ts";
import { jobs } from "./areas/jobs.ts";
import { profile } from "./areas/profile.ts";
import { settings } from "./areas/settings.ts";
import { street } from "./areas/street.ts";

/** The frame's own pages. */
const frame = {
  more: {
    path: "more",
    title: "More",
    place: "more",
    load: () => import("./More"),
  },
  /** An address that names no page. It keeps the address. */
  lost: {
    path: "",
    title: "Nothing here",
    place: null,
    load: () => import("./Lost"),
  },
} satisfies Record<string, RouteDef>;

const ALL = { ...street, ...desk, ...jobs, ...profile, ...settings, ...frame };
export type RouteId = keyof typeof ALL;
export const ROUTES: Record<RouteId, RouteDef> = ALL;

export const HOME: RouteId = "street";

export interface Route {
  id: RouteId;
  def: RouteDef;
  params: Record<string, string>;
  query: URLSearchParams;
  /** The hash it was read from, without `#`. */
  hash: string;
}

/** The route a hash names, or null when it names none. */
export function match(hash: string): Route | null {
  const raw = hash.replace(/^#\/?/, "");
  const [path, search = ""] = raw.split("?");
  const parts = path.split("/").filter(Boolean);
  for (const [id, def] of Object.entries(ROUTES)) {
    const pattern = def.path.split("/");
    if (pattern.length !== parts.length) continue;
    const params: Record<string, string> = {};
    const ok = pattern.every((segment, index) => {
      if (segment.startsWith(":")) {
        try {
          params[segment.slice(1)] = decodeURIComponent(parts[index]);
        } catch {
          return false;
        }
        return true;
      }
      return segment === parts[index];
    });
    if (ok)
      return {
        id: id as RouteId,
        def,
        params,
        query: new URLSearchParams(search),
        hash: raw,
      };
  }
  return null;
}

/** The route a hash shows: the street without one, `lost` for an unknown one. */
export function resolve(hash: string): Route {
  const raw = hash.replace(/^#/, "");
  return (
    match(raw || ROUTES[HOME].path) ?? {
      id: "lost",
      def: ROUTES.lost,
      params: {},
      query: new URLSearchParams(),
      hash: raw,
    }
  );
}

/** The hash of a route: href("application", { id }, { tab: "documents" }). */
export function href(
  id: RouteId,
  params: Record<string, string> = {},
  query: Record<string, string | undefined> = {},
) {
  const path = ROUTES[id].path
    .split("/")
    .map((segment) =>
      segment.startsWith(":")
        ? encodeURIComponent(params[segment.slice(1)] ?? "")
        : segment,
    )
    .join("/");
  const search = new URLSearchParams(
    Object.entries(query).filter(
      (entry): entry is [string, string] => !!entry[1],
    ),
  ).toString();
  return `#${path}${search ? "?" + search : ""}`;
}
