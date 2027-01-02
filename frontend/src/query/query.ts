// The data layer: TanStack Query over the generated client (src/api).
//
// Query keys start with the resource, the first segment of its REST path:
//   ["jobs", "list", filters]   ["jobs", "one", id]   ["applications", "count"]
// A mutation names the resources it touches and invalidates them by that
// prefix (`touches: ["jobs", "applications"]`). Refetch on focus, and polling
// of what changes on its own, keep data fresh; there is no Refresh button.
import {
  QueryClient,
  onlineManager,
  partialMatchKey,
  type Query,
  type QueryKey,
} from "@tanstack/react-query";
import { useState } from "react";
import { ApiError } from "../api/client";
import { isOffline, onConnection } from "../ui/Frame";

/** A REST resource: the first segment of its path under /api/v1. */
export type Resource =
  | "applications"
  | "at-login"
  | "automation"
  | "awake"
  | "backups"
  | "career"
  | "collection"
  | "devices"
  | "documents"
  | "events"
  | "files"
  | "jobs"
  | "matching"
  | "notes"
  | "phone"
  | "preferences"
  | "preparation"
  | "profiles"
  | "providers"
  | "settings"
  | "skills"
  | "sources"
  | "stats"
  | "tasks"
  | "templates"
  | "tokens"
  | "updates"
  | "workspace";

/**
 * How often the lists that change on their own (new jobs, the counts, the
 * first page of applications, sources being checked) are read again.
 */
export const POLL_MS = 30_000;

/**
 * What could not be read again is asked for until chai answers, also where
 * nothing else reads it by itself. A read with its own pace goes by this too.
 */
export const untilRead = ({
  state,
}: {
  state: { data: unknown; error: unknown };
}) => (state.data !== undefined && state.error ? POLL_MS : false);

/** The counts of all jobs without a filter, shared by Jobs and Street. */
export const jobCountsKey = ["jobs", "count", { groups: true }] as const;

// A read waits while chai cannot be reached, not whenever there is no network.
onlineManager.setEventListener((setOnline) =>
  onConnection(() => setOnline(!isOffline())),
);

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: true,
      refetchInterval: untilRead,
      // A missing record or a refused request does not get better by retrying.
      retry: (count, error) =>
        count < 2 && !(error instanceof ApiError && error.status < 500),
    },
    mutations: { retry: false },
  },
});

/**
 * Whether each read has an answer of now, and not only the one kept from
 * before. A form takes what it begins with only once, so it waits for this.
 * Later reads change nothing: the form stays.
 */
export function useAnswered(
  ...reads: { isFetched: boolean; isFetching: boolean }[]
) {
  const [once, setOnce] = useState(false);
  const answered =
    once || reads.every((read) => read.isFetched && !read.isFetching);
  if (answered && !once) setOnce(true);
  return answered;
}

/**
 * Read again every query of these resources that is on screen, except the
 * reads of a record just deleted (`drops`): those are removed, not read
 * again, since they could only answer 404.
 */
export function invalidate(
  resources: readonly Resource[],
  drops: readonly QueryKey[] = [],
) {
  const dropped = (query: Query) =>
    drops.some((key) => partialMatchKey(query.queryKey, key));
  return Promise.all(
    resources.map((resource) => {
      const filters = {
        queryKey: [resource],
        predicate: (query: Query) => !dropped(query),
      };
      // invalidateQueries joins a first read that is on its way, and that one
      // may have begun before the write.
      for (const query of queryClient
        .getQueryCache()
        .findAll({ ...filters, type: "active" }))
        if (query.state.data === undefined) void query.cancel({ silent: true });
      return queryClient.invalidateQueries(filters);
    }),
  ).then(() => {
    for (const queryKey of drops)
      queryClient.removeQueries({ queryKey, type: "inactive" });
  });
}
